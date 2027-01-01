"""Cards for units their country's dataset does not draw as one, all ruled 2026-12-29 by Jens Nordmark (@nordmarj):

- **Lefke**, a GADM unit divided along an Overture division's line (`boundaries.GADM_DIVIDED`);
- **Rose Atoll**, a unit GADM lacks added from an Overture region cut to land (`boundaries.GADM_ADDED`);
- **Greater Lomé**, GADM's prefectures carved out (`boundaries.GADM_CARVED`);
- **Abyei**, an other-area card that takes the shape of a disputed area (`boundaries.TIER_CLAIMS`), so its fill ends on
  the line drawn round the claim, and **Nevis**, a union; an area drawn as one Overture division is read too
  (`boundaries.TIER_DIVISIONS`);
- **Sri Lanka's provinces** as its first level, each GADM's districts taken as one (`boundaries.GADM_JOINED`), and its
  districts, their codes and keys kept, as its second.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import geopandas as gpd
import pytest
from shapely.geometry import MultiPolygon, Point, box
from shapely.ops import unary_union

from src import boundaries, config, datasets, datastamp, gadmiso, iso3166_2, judgements, keys, notes, overture, secondlevel
from src.boundaries import RegionRecord
from src.codes import Level, RegionCode

DATA = datasets.path("boundaries")
AREAS = datasets.path("overture") / overture.prefix(overture.RELEASE, "divisions", "division_area")
needs_data = pytest.mark.skipif(not any(AREAS.glob("*.parquet")) or not all(
    (DATA / f"gadm41_{c}.gpkg").exists() for c in ("ZNC", "ASM", "TGO", "KNA", "LKA")), reason="GADM or Overture not mirrored")
NEW = ("TG-L", "KN-N", "CYN.6_1", "ASM.5_1", "SD-ABY", *(f"LK-{n}" for n in range(1, 10)))


def _code(value, iso3):
    return RegionCode(value=value, level=Level.ADM1, country=iso3)


def _km2(geometry) -> float:
    return gpd.GeoSeries([geometry], crs="EPSG:4326").to_crs("EPSG:6933").area.iloc[0] / 1e6


# --- the tables -----------------------------------------------------------------------------------------------------

def _tables(tmp_path, table, *rows):
    for name in judgements.COLUMNS:
        shutil.copy(judgements.NOTES / name, tmp_path / name)
    header = "\t".join([*judgements.COLUMNS[table], "#why"])
    (tmp_path / table).write_text("\n".join([header, *rows]) + "\n", encoding="utf-8")
    return tmp_path


def test_a_divided_an_added_and_a_division_row_are_read(tmp_path):
    out = judgements.load(_tables(tmp_path, "reorganised_units.tsv",
                                  "XXX.6_1\tgadm-divided\tXXX\tNew\t-\tDistrict\t-\t-\tXXX.3_1\tovt abc\twhy",
                                  "XXX.7_1\tgadm-added\tXXX\tIsle\t-\tDistrict\t-\tovt def\t-\t-\twhy"))
    assert out["GADM_DIVIDED"] == {"XXX.6_1": ("XXX", "New", "District", "XXX.3_1", "abc")}
    assert out["GADM_ADDED"] == {"XXX.7_1": ("XXX", "Isle", "District", "def")}
    out = judgements.load(_tables(tmp_path, "reorganised_units.tsv",
                                  "XX-1\tgadm-joined\tXXX\tNorth\t-\tProvince\t-\t-\tXXX.1_1, XXX.2_1\t-\twhy"))
    assert out["GADM_JOINED"] == {"XX-1": ("XXX", "North", "Province", ("XXX.1_1", "XXX.2_1"))}
    out = judgements.load(_tables(tmp_path, "level0_units.tsv", "XX-AB\ttier\tovt-division\tabc\tAb\t-\t-\tarea\twhy"))
    assert out["TIER_UNITS"] == {"XX-AB": "ovt-division"} and out["TIER_UNIONS"] == {}
    assert out["TIER_DIVISIONS"] == {"XX-AB": ("Ab", "area", "abc")} and out["TIER_CLAIMS"] == {}
    out = judgements.load(_tables(tmp_path, "level0_units.tsv", "XX-AB\ttier\tne-disputed\tB99\tAb\t1.5\t0.5\tarea\twhy"))
    assert out["TIER_UNITS"] == {"XX-AB": "ne-disputed"} and out["TIER_DIVISIONS"] == {}
    assert out["TIER_CLAIMS"] == {"XX-AB": ("Ab", "area", "B99", 1.5, 0.5)}


@pytest.mark.parametrize("table, row", [
    ("reorganised_units.tsv", "XXX.6_1\tgadm-divided\tXXX\tNew\t-\tDistrict\t-\t-\tXXX.3_1\tcod 2 X1\twhy"),
    ("reorganised_units.tsv", "XXX.6_1\tgadm-divided\tXXX\tNew\t-\tDistrict\t-\t-\tXXX.3_1\t-\twhy"),
    ("reorganised_units.tsv", "XXX.7_1\tgadm-added\tXXX\tIsle\t-\tDistrict\t-\t-\t-\t-\twhy"),
    ("level0_units.tsv", "XX-AB\ttier\tovt-division\t-\tAb\t-\t-\tarea\twhy"),
    ("level0_units.tsv", "XX-AB\ttier\tovt-division\tabc\t-\t-\t-\tarea\twhy"),
    ("level0_units.tsv", "XX-AB\ttier\tovt-division\tabc\tAb\t-\t-\t-\twhy"),
    ("level0_units.tsv", "XX-AB\ttier\tne-disputed\t-\tAb\t1.5\t0.5\tarea\twhy"),
    ("level0_units.tsv", "XX-AB\ttier\tne-disputed\tB99\tAb\t-\t-\tarea\twhy"),
    ("level0_units.tsv", "XX-AB\ttier\tne-disputed\tB99\tAb\t1.5\t0.5\t-\twhy")])
def test_a_row_without_its_division_claim_name_or_category_is_refused(tmp_path, table, row):
    with pytest.raises(judgements.JudgementTableError):
        judgements.load(_tables(tmp_path, table, row))


# --- dividing a unit --------------------------------------------------------------------------------------------------

def _adm1(**units):
    frame = gpd.GeoDataFrame({"GID_1": list(units), "GID_0": "XXX", "COUNTRY": "Xland", "NAME_1": list(units),
                              "NL_NAME_1": "x", "ENGTYPE_1": "District"}, geometry=list(units.values()), crs="EPSG:4326")
    return frame.set_index("GID_1", drop=False)


def test_a_divided_unit_leaves_no_crumb_and_no_other_unit_changes():
    # The old unit: a mainland, an exclave in the west the clip covers in part, and a far islet in the east.
    old = MultiPolygon([box(0, 0, 10, 4), box(-6, 0, -4, 2), box(14, 0, 14.5, 0.5)])
    # The clip takes the west, leaves a strip of coast cut off (y > 3 west of x = 2), and has a piece of its own inside.
    clip = unary_union([box(-5, 0, 4, 3), box(2, 0, 4, 4), box(7, 1, 7.2, 1.2)])
    frame = _adm1(A=old, B=box(0, 4, 10, 8))
    out = boundaries.divide_gadm(frame, {"N": ("New", "District", "A", clip)})
    assert out.loc["N", "geometry"].equals(unary_union([box(0, 0, 4, 4), box(-6, 0, -4, 2)]))
    assert out.loc["A", "geometry"].equals(unary_union([box(4, 0, 10, 4), box(14, 0, 14.5, 0.5)]))
    assert unary_union([out.loc["N", "geometry"], out.loc["A", "geometry"]]).equals(old)
    assert out.loc["B", "geometry"].equals(frame.loc["B", "geometry"])
    assert list(out.index) == ["A", "B", "N"] and out.loc["N", "GID_1"] == "N"
    assert tuple(out.loc["N", ["NAME_1", "ENGTYPE_1", "GID_0", "COUNTRY", "NL_NAME_1"]]) == \
        ("New", "District", "XXX", "Xland", "")
    assert frame.loc["A", "geometry"].equals(old)                       # the frame handed in is not touched


@pytest.mark.parametrize("code, gid, clip, match", [
    ("N", "Z", box(0, 0, 1, 1), "no unit Z"), ("B", "A", box(0, 0, 1, 1), "already draws"),
    ("N", "A", box(20, 20, 21, 21), "the new unit no ground"), ("N", "A", box(-1, -1, 9, 9), "A no ground")])
def test_a_division_that_no_longer_fits_is_refused(code, gid, clip, match):
    with pytest.raises(LookupError, match=match):
        boundaries.divide_gadm(_adm1(A=box(0, 0, 2, 2), B=box(2, 0, 4, 2)), {code: ("New", "District", gid, clip)})


def test_an_added_unit_is_refused_where_gadm_draws_the_ground():
    frame = _adm1(A=box(0, 0, 2, 2))
    out = boundaries.add_gadm_units(frame, {"N": ("Isle", "District", box(5, 5, 6, 6))})
    assert out.loc["N", "geometry"].equals(box(5, 5, 6, 6)) and out.loc["A", "geometry"].equals(box(0, 0, 2, 2))
    for code, ground in (("N", box(1, 1, 3, 3)), ("A", box(5, 5, 6, 6))):
        with pytest.raises(LookupError, match="already draws"):
            boundaries.add_gadm_units(frame, {code: ("Isle", "District", ground)})


# --- an area drawn as one division ------------------------------------------------------------------------------------

def _drawn_store(monkeypatch):
    """A store of one drawn country, `XXX`, three degrees wide."""
    store = boundaries.BoundaryStore.__new__(boundaries.BoundaryStore)
    store.defunct = {}
    for name, answer in (("country_geometry", box(0, 0, 3, 1)), ("_country_of", "XXX"), ("_continent_of", "Asia"),
                         ("_country_row", {"NAME_EN": "Xland"})):
        monkeypatch.setattr(store, name, lambda _x, answer=answer: answer, raising=False)
    return store


def test_a_division_card_is_the_divisions_land_with_the_rest_of_its_country_beside_it(monkeypatch):
    monkeypatch.setattr(boundaries, "TIER_UNITS", {"XX-AB": "ovt-division"})
    monkeypatch.setattr(boundaries, "TIER_DIVISIONS", {"XX-AB": ("Ab", "area", "abc")})
    store = _drawn_store(monkeypatch)
    monkeypatch.setattr(store, "ovt_division_land", lambda ids: {i: box(0, 0, 1, 1) for i in ids}, raising=False)
    ab = _code("XX-AB", "XXX")
    assert store.apart_source(ab) == "ovt-division"
    record = store._adm1_record(ab)
    assert isinstance(record, RegionRecord) and record.geometry.equals(box(0, 0, 1, 1))
    assert (record.name_en, record.category, record.admin) == ("Ab", "area", "Xland")
    assert record.sources == [boundaries.OVERTURE_ATTRIBUTION]
    frame = store._source_frame("XXX", "ovt-division")
    assert list(frame.index) == ["XX-AB", "XXX-rest"] and frame.geometry.iloc[1].equals(box(1, 0, 3, 1))
    monkeypatch.setattr(boundaries, "TIER_DIVISIONS", {})
    with pytest.raises(LookupError):
        store.__class__.division_frame(type(store).__new__(type(store)), "XXX")


def _claim_store(monkeypatch, areas, features):
    """`_drawn_store` with a card that takes the shape of disputed area B99, over the areas and polygons given."""
    monkeypatch.setattr(boundaries, "TIER_UNITS", {"XX-AB": "ne-disputed"})
    monkeypatch.setattr(boundaries, "TIER_CLAIMS", {"XX-AB": ("Ab", "area", "B99", 0.5, 0.5)})
    store = _drawn_store(monkeypatch)
    monkeypatch.setattr(store, "disputed_areas", areas, raising=False)
    monkeypatch.setattr(store, "disputed_features", lambda: features, raising=False)
    return store


def test_a_claim_card_is_the_disputed_area_with_the_rest_of_its_country_beside_it(monkeypatch):
    store = _claim_store(monkeypatch, {"B99": {"case": "neutral"}}, {"B99": box(0, 0, 1, 1), "B98": box(2, 0, 3, 1)})
    ab = _code("XX-AB", "XXX")
    assert store.apart_source(ab) == "ne-disputed"
    record = store._adm1_record(ab)
    assert record.geometry.equals(box(0, 0, 1, 1)) and record.sources == [boundaries.NE_ATTRIBUTION]
    assert (record.name_en, record.category, record.admin, record.sovereign_code) == ("Ab", "area", "Xland", "XXX")
    frame = store._source_frame("XXX", "ne-disputed")
    assert list(frame.index) == ["XX-AB", "XXX-rest"] and frame.geometry.iloc[1].equals(box(1, 0, 3, 1))
    monkeypatch.setattr(boundaries, "TIER_CLAIMS", {})
    with pytest.raises(LookupError, match="no card drawn as a disputed area"):
        _drawn_store(monkeypatch).claim_frame("XXX")


@pytest.mark.parametrize("areas, features, said", [
    ({}, {"B99": box(0, 0, 1, 1)}, "B99, which disputed_areas.tsv does not list"),
    ({"B99": {"case": "settled"}}, {"B99": box(0, 0, 1, 1)}, r"B99, which .* does not draw \(case settled\)"),
    ({"B99": {"case": "neutral"}}, {"B97": box(0, 0, 1, 1)}, "B99, but .* has no such area"),
    ({"B99": {"case": "neutral"}}, {"B99": box(2, 0, 3, 1)}, "B99, but .* draws it without 0.5 0.5")])
def test_a_claim_that_is_gone_renamed_or_redrawn_stops_the_run(monkeypatch, areas, features, said):
    store = _claim_store(monkeypatch, areas, features)
    with pytest.raises(LookupError, match="XX-AB takes the shape of disputed area " + said):
        store._adm1_record(_code("XX-AB", "XXX"))
    # The key holds the failure, so no map drawn before it is served for the card.
    assert datastamp.claim_area_digest(store, "XX-AB") == ["unreadable", "LookupError"]


# --- the keys ---------------------------------------------------------------------------------------------------------

class _StampStore:
    no_subdivisions, gadm_adm1_stale, overture_dir = set(), set(), None

    def __init__(self, data_dir):
        self.data_dir = data_dir

    def subdivision_source(self, iso3):
        return "gadm"

    def alpha3_to_alpha2(self):
        return {}

    def _country_of(self, value):
        return {"SD": "SDN", "TD": "TCD"}[str(value)[:2]]


def test_each_new_row_moves_its_own_countrys_key_alone(monkeypatch, tmp_path):
    monkeypatch.setattr(boundaries, "division_digest", lambda division, _dir: [division])
    monkeypatch.setattr(boundaries, "division_coast_digest", lambda division, _dir: [division])
    store = _StampStore(tmp_path)

    def all_keys():
        return {iso3: datastamp.country_component(store, None, iso3) for iso3 in ("CYN", "ASM", "SDN", "FRA")}

    before = all_keys()
    for name, moved in (("GADM_DIVIDED", "CYN"), ("GADM_ADDED", "ASM")):
        with monkeypatch.context() as m:
            m.setattr(boundaries, name, {})
            after = all_keys()
        assert {iso3 for iso3 in before if before[iso3] != after[iso3]} == {moved}, name


@pytest.mark.parametrize("source", ["ovt-division", "ne-disputed"])
def test_an_area_redrawn_moves_its_own_card_alone(monkeypatch, tmp_path, source):
    """The card keys on its own source's component, which holds its polygon; its country's cards on GADM's."""
    store = _StampStore(tmp_path)
    monkeypatch.setattr(boundaries, "TIER_DIVISIONS", {"SD-AB": ("Ab", "area", "abc")})
    monkeypatch.setattr(boundaries, "TIER_CLAIMS", {"SD-AB": ("Ab", "area", "B99", 0.5, 0.5)})
    digests = {"ovt-division": (boundaries, "division_digest"), "ne-disputed": (datastamp, "claim_area_digest")}

    def drawn(shape):
        for owner, name in digests.values():
            monkeypatch.setattr(owner, name, lambda *_a: [shape])
        return (datastamp.country_component(store, None, "SDN", source),
                {iso3: datastamp.country_component(store, None, iso3) for iso3 in ("SDN", "TCD", "SSD")})

    area, others = drawn("as it was")
    assert drawn("as it was") == (area, others)
    after, others_after = drawn("redrawn")
    assert after != area and others_after == others


# --- the cards as the tables have them --------------------------------------------------------------------------------

def test_the_new_cards_have_a_key_each_and_sri_lankas_districts_keep_theirs():
    held = {e.code: e for e in keys.load_entities()}
    assert set(NEW) <= set(held) and all(held[c].status == keys.LIVE for c in NEW)
    assert (held["LK-11"].key, held["LK-52"].key) == ("T001985", "T001975")
    districts = {u.code: u for u in secondlevel.of_country("LKA")}
    assert len(districts) == 25 and {(u.dataset, u.level) for u in districts.values()} == {("gadm", 1)}
    # A district's code opens with its province's digit, as ISO 3166-2 numbers them.
    assert all(u.parent == code[:4] and u.category == "district" for code, u in districts.items())
    assert not any(gadmiso.is_rekeyed(code) for code in districts)
    # A province's row lists the GADM units its districts' rows name, each once.
    joined = {code: entry[3] for code, entry in boundaries.GADM_JOINED.items() if entry[0] == "LKA"}
    assert {code: sorted(gids) for code, gids in joined.items()} == {
        f"LK-{n}": sorted(u.unit for u in districts.values() if u.parent == f"LK-{n}") for n in range(1, 10)}


def test_a_code_the_register_lacks_is_provisional():
    assert "TG-L" in iso3166_2.PROVISIONAL and "SD-ABY" in iso3166_2.PROVISIONAL
    assert iso3166_2.holds("KN-N") and all(iso3166_2.holds(f"LK-{n}") for n in range(1, 10))


def test_mint_takes_a_code_no_table_of_cards_holds_yet():
    entities = [keys.Entity("T000001", "TGO", "g", keys.LIVE)]
    assert [(e.key, e.code) for e in keys.mint(entities, {"TGO": keys.LIVE, "TG-L": keys.LIVE})] == [("T000002", "TG-L")]


def test_nevis_and_abyei_are_areas_within_a_country():
    assert notes.card_level(_code("KN-N", "KNA")) == notes.card_level(_code("SD-ABY", "SDN")) == notes.OTHER_AREA
    assert boundaries.TIER_UNIONS["KN-N"][2] == ("KN-04", "KN-05", "KN-07", "KN-10", "KN-12")


@pytest.fixture(scope="module")
def store():
    return boundaries.BoundaryStore.from_config(config.RunConfig.load(Path("config.toml")), allow_download=False)


@needs_data
def test_lefke_and_guzelyurt_are_the_old_district_exactly(store, monkeypatch):
    new = store.adm1_cards("CYN")
    assert boundaries.OVERTURE_ATTRIBUTION in store.record(_code("CYN.1_1", "CYN")).sources
    monkeypatch.setattr(boundaries, "GADM_DIVIDED", {})
    old = boundaries.BoundaryStore.from_config(config.RunConfig.load(Path("config.toml")), allow_download=False).adm1("CYN")
    lefke, rest = new.loc["CYN.6_1", "geometry"], new.loc["CYN.3_1", "geometry"]
    assert _km2(lefke.union(rest).symmetric_difference(old.loc["CYN.3_1", "geometry"])) < 1e-3
    assert _km2(lefke.intersection(rest)) < 1e-6
    assert (_km2(lefke), _km2(rest)) == (pytest.approx(130.1, abs=0.5), pytest.approx(215.7, abs=0.5))
    # Erenköy (Kokkina) and Lefke town; Güzelyurt town (Morphou), in one piece.
    assert lefke.covers(Point(32.61, 35.18)) and lefke.covers(Point(32.85, 35.11)) and lefke.covers(Point(32.866, 35.098))
    assert rest.covers(Point(32.99, 35.20)) and rest.geom_type == "Polygon"
    for code in ("CYN.1_1", "CYN.2_1", "CYN.4_1", "CYN.5_1"):
        assert new.loc[code, "geometry"].equals_exact(old.loc[code, "geometry"], 0)


@needs_data
def test_rose_atoll_is_its_two_islets_on_overtures_land(store):
    record = store.record(_code("ASM.5_1", "ASM"))
    assert _km2(record.geometry) == pytest.approx(0.08, abs=0.005) and len(record.geometry.geoms) == 2
    assert record.sources[1:3] == [boundaries.OVERTURE_ATTRIBUTION, boundaries.OVERTURE_LAND_ATTRIBUTION]
    assert len(store.subdivision_frame("ASM")) == 5


@needs_data
def test_greater_lome_abyei_and_nevis_leave_their_neighbours_whole(store):
    togo = store.adm1_cards("TGO")
    assert _km2(togo.loc["TG-L", "geometry"]) == pytest.approx(382.0, abs=0.1)
    assert _km2(togo.loc["TG-L", "geometry"].intersection(togo.loc["TG-M", "geometry"])) < 1e-6
    assert list(store._source_frame("SDN", "ne-disputed").index) == ["SD-ABY", "SDN-rest"]
    assert "SD-ABY" not in store.subdivision_frame("SDN").index and "KN-N" not in store.subdivision_frame("KNA").index
    assert _km2(store.record(_code("KN-N", "KNA")).geometry) == pytest.approx(93.8, abs=0.2)


@needs_data
def test_abyeis_fill_ends_on_the_line_drawn_round_the_claim(store):
    """Ruled 2026-12-29 by Jens Nordmark (@nordmarj): "Fill to the line". The claim is read here from Natural Earth's own
    file, and the line from the borders the maps draw."""
    record = store.record(_code("SD-ABY", "SDN"))
    layer = gpd.read_file(next((DATA / "ne_10m_admin_0_disputed_areas").glob("*.shp")))
    claim = unary_union(list(layer.loc[layer["BRK_A3"] == "B13"].geometry))
    assert _km2(record.geometry) == pytest.approx(10876, abs=5)
    assert _km2(record.geometry.symmetric_difference(claim)) < 1e-3
    point = Point(28.43493, 9.59525)                                      # Abyei town, `capital_points.tsv`
    assert record.geometry.covers(point)
    lines = store.disputed_lines()
    near = record.geometry.buffer(0.2)
    beside = [part for line in (lines.solid, lines.dashed, lines.restyle)
              for part in getattr(line.intersection(near), "geoms", [line.intersection(near)]) if not part.is_empty]
    assert beside and all(part.difference(record.geometry.boundary.buffer(1e-6)).length < 1e-6 for part in beside)
    assert record.sources[0] == boundaries.NE_ATTRIBUTION and boundaries.OVERTURE_ATTRIBUTION not in record.sources


@needs_data
def test_a_province_is_the_union_of_its_districts_and_they_are_gadms_own(store):
    provinces, districts = store.subdivision_frame("LKA").geometry, store.second_level_frame("LKA").geometry
    assert list(provinces.index) == [f"LK-{n}" for n in range(1, 10)] and len(districts) == 25
    gadm = store.adm1("LKA").geometry
    assert all(districts[u.code].equals_exact(gadm[u.unit], 0) for u in secondlevel.of_country("LKA"))
    for code, province in provinces.items():
        members = [g for c, g in districts.items() if c.startswith(code)]
        assert _km2(unary_union(members).symmetric_difference(province)) < 1e-6, code
        # No border between its districts is left: no line of the province lies inside it, and no sliver is a hole.
        assert not any(part.interiors for part in getattr(province, "geoms", [province])), code
        assert province.boundary.length < sum(g.boundary.length for g in members), code
    assert _km2(unary_union(list(provinces))) == pytest.approx(sum(map(_km2, provinces)), abs=1e-3)
    for code, category in (("LK-1", "province"), ("LK-41", "district")):
        record = store.record(_code(code, "LKA"))
        # GADM's ground, and Overture's water for the listed lakes; no division of Overture's.
        assert record.category == category and record.sources[0] == boundaries.gadm_attribution("LKA")
        assert boundaries.OVERTURE_ATTRIBUTION not in record.sources


def test_joined_units_stand_in_their_members_place():
    out = boundaries.join_gadm(_adm1(**{"XXX.1_1": box(0, 0, 1, 1), "XXX.2_1": box(1, 0, 2, 1), "XXX.3_1": box(5, 0, 6, 1)}),
                               {"XX-1": ("North", "Province", ("XXX.1_1", "XXX.2_1"))})
    assert list(out.index) == ["XXX.3_1", "XX-1"] == list(out["GID_1"])
    assert out.loc["XX-1", "geometry"].equals(box(0, 0, 2, 1)) and out.loc["XX-1", "geometry"].geom_type == "Polygon"
    assert (out.loc["XX-1", "NAME_1"], out.loc["XX-1", "ENGTYPE_1"], out.loc["XX-1", "COUNTRY"]) == ("North", "Province", "Xland")


@pytest.mark.parametrize("units, said", [
    ({"XX-1": ("N", "P", ("XXX.1_1", "XXX.9_1"))}, "no unit XXX.9_1"),
    ({"XX-1": ("N", "P", ("XXX.1_1",)), "XX-2": ("S", "P", ("XXX.1_1",))}, "XXX.1_1 is listed twice"),
    ({"XXX.2_1": ("N", "P", ("XXX.1_1",))}, "already draws XXX.2_1")])
def test_a_joined_row_gadm_does_not_bear_out_is_refused(units, said):
    with pytest.raises(LookupError, match=said):
        boundaries.join_gadm(_adm1(**{"XXX.1_1": box(0, 0, 1, 1), "XXX.2_1": box(1, 0, 2, 1)}), units)


@needs_data
def test_a_tier_on_gadms_first_level_needs_its_units_joined(monkeypatch):
    fresh = boundaries.BoundaryStore.from_config(config.RunConfig.load(Path("config.toml")), allow_download=False)
    monkeypatch.setattr(boundaries, "GADM_JOINED", {c: e for c, e in boundaries.GADM_JOINED.items() if c != "LK-1"})
    with pytest.raises(LookupError, match="LKA.10_1, LKA.5_1, LKA.7_1 are first-level cards of LKA too"):
        fresh.second_level_frame("LKA")


@needs_data
def test_a_joined_row_moves_the_provinces_key_and_no_districts(store, monkeypatch):
    before = [datastamp.country_component(store, None, *of) for of in (("LKA",), ("LKA", "level2"), ("TGO",))]
    monkeypatch.setitem(boundaries.GADM_JOINED, "LK-1", ("LKA", "Western Province", "Province", ("LKA.5_1", "LKA.7_1")))
    after = [datastamp.country_component(store, None, *of) for of in (("LKA",), ("LKA", "level2"), ("TGO",))]
    assert after[0] != before[0] and after[1:] == before[1:]
