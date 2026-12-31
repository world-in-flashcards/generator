"""Run A's reorganised units, ruled 2026-10-20 by Jens Nordmark (@nordmarj).

- **Angola** is drawn from the World Bank's version 3 (`wb`), the 21 provinces of Lei n.º 14/24, keyed by
  `boundaries.WORLDBANK_CODES`; Cuando Cubango (`AGO.5_1`) is defunct, still drawn by GADM.
- **The Republic of the Congo** is drawn from Overture, Djoué-Léfini, Nkéni-Alima and Congo-Oubangui cut out of
  it by COD-AB's districts (`boundaries.OVERTURE_UNITS_CUT`).
- **Guinea** stays on GADM, Siguiri and Beyla regions carved out as GADM's prefectures (`boundaries.GADM_CARVED`), Beyla
  with Macenta's Kouankan sub-prefecture (ruled 2026-10-21).
- **Oman** is drawn from Overture.
- **Egypt** stays on GADM, Luxor given the ground of Overture's EG-LX that GADM files under Qena
  (`boundaries.GADM_GROUND_MOVED`).

The geometry tests read the mirrored datasets and skip where they are absent; the table and key tests do not.
"""

from pathlib import Path

import geopandas as gpd
import pytest
from shapely.geometry import Point, box

from src import boundaries, datastamp, defunct, iso3166_2, overture
from src.boundaries import BoundaryStore
from src import datasets

DATA = datasets.path("boundaries")
WB = DATA / "worldbank" / "World Bank Official Boundaries - Admin 1.gpkg"
AREAS = datasets.path("overture") / overture.prefix(overture.RELEASE, "divisions", "division_area")
CODAB = datasets.path("codab")
needs_wb = pytest.mark.skipif(not WB.exists(), reason="the World Bank's admin 1 not mirrored")
needs_ovt = pytest.mark.skipif(not any(AREAS.glob("*.parquet")) or not any(CODAB.glob("*")),
                               reason="Overture's divisions or COD-AB not mirrored")
needs_gadm = pytest.mark.skipif(not (DATA / "gadm41_GIN.gpkg").exists() or not (DATA / "gadm41_EGY.gpkg").exists(),
                                reason="GADM's Guinea or Egypt not on disk")

NEW = {"AO-CDO", "AO-CGO", "AO-IBE", "AO-MLE", "CG-17", "CG-18", "CG-19", "GN-S", "GN-Y"}


@pytest.fixture(scope="module")
def store():
    from src.config import RunConfig

    return BoundaryStore.from_config(RunConfig.load(Path("config.toml")), allow_download=False)


def unit_at(frame: gpd.GeoDataFrame, lon: float, lat: float) -> list[str]:
    return [code for code, geometry in zip(frame.index, frame.geometry) if geometry.contains(Point(lon, lat))]


# --- the tables -------------------------------------------------------------------------------------


def test_every_new_code_is_provisional_and_absent_from_the_register():
    for code in NEW:
        assert code in iso3166_2.PROVISIONAL, code
        assert not iso3166_2.holds(code), code
        assert "Replace with ISO's code" in iso3166_2.PROVISIONAL[code]


def test_the_world_banks_angolan_codes_are_the_registers_and_four_provisional():
    table = boundaries.WORLDBANK_CODES["AGO"]
    assert len(table) == len(set(table.values())) == 21
    for code in table.values():
        assert iso3166_2.holds(code) or code in iso3166_2.PROVISIONAL, code
    assert {c for c in table.values() if not iso3166_2.holds(c)} == {"AO-CDO", "AO-CGO", "AO-IBE", "AO-MLE"}
    assert set(boundaries.WORLDBANK_ITEMS) == {"AO-CDO", "AO-CGO", "AO-IBE", "AO-MLE"}


def test_the_config_draws_each_country_as_ruled():
    from src.config import load_subdivision_sources

    _, sources = load_subdivision_sources(Path("subdivision_sources.toml"))
    assert (sources["AGO"], sources["COG"], sources["GIN"], sources["OMN"]) == ("wb", "ovt", "gadm", "ovt")
    assert sources.get("EGY", "gadm") == "gadm"


def test_cuando_cubango_is_defunct_and_drawn_by_gadm():
    assert defunct.drawn_by(datasets.resolve("assets/notes/regions.tsv"))["AGO.5_1"] == "gadm"
    row = defunct.load(datasets.resolve("assets/notes/defunct.tsv"))["AGO.5_1"]
    assert "AO-CDO" in row["defunct_successors"] and "AO-CGO" in row["defunct_successors"]


# --- the geometry helpers, on shapes ----------------------------------------------------------------


def frame(**units):
    f = gpd.GeoDataFrame({"code": list(units), "name_en": list(units), "name_local": "", "local_type": "",
                          "wikidata": ""}, geometry=list(units.values()), crs="EPSG:4326")
    return f.set_index("code", drop=False)


def test_a_cut_unit_takes_its_givers_ground_inside_the_clip_and_the_strip_beside_it():
    f = frame(A=box(0, 0, 4, 4), B=box(4, 0, 8, 4))
    # The clip runs 0.01 short of A's east edge: the 0.01-wide strip left between it and B goes to the new unit.
    cut = boundaries.cut_units(f, {"N": ("New", "Nouveau", "Q1", ("A",), box(1, 0, 3.99, 4))})
    assert set(cut.index) == {"A", "B", "N"}
    assert cut.loc["N", "geometry"].area == pytest.approx(12.0, rel=1e-3)
    assert cut.loc["A", "geometry"].area == pytest.approx(4.0, rel=1e-3)
    assert cut.loc["B", "geometry"].equals(box(4, 0, 8, 4))
    assert cut.loc["N", "wikidata"] == "Q1" and cut.loc["N", "name_local"] == "Nouveau"


def test_a_cut_that_adds_nothing_or_names_an_undrawn_giver_is_refused():
    f = frame(A=box(0, 0, 4, 4))
    with pytest.raises(LookupError, match="adds no ground"):
        boundaries.cut_units(f, {"N": ("N", "", "", ("A",), box(10, 10, 11, 11))})
    with pytest.raises(LookupError, match="not drawn"):
        boundaries.cut_units(f, {"N": ("N", "", "", ("Z",), box(0, 0, 1, 1))})


def test_a_fragment_the_cut_leaves_goes_to_the_unit_it_shares_most_edge_with():
    f = frame(A=box(0, 0, 4, 4), B=box(4, 0, 8, 4))
    # The clip leaves a 1x0.5 corner of A cut off, touching B along 0.5 and the new unit along 1.5.
    clip = box(0, 0, 4, 4).difference(box(0, 0, 1, 1)).union(box(0, 0, 1, 0.5)).difference(box(3, 3, 4, 3.5))
    cut = boundaries.cut_units(f, {"N": ("N", "", "", ("A",), clip.intersection(box(0, 0, 3.99, 4)))})
    for code in cut.index:
        geometry = cut.loc[code, "geometry"]
        assert len(getattr(geometry, "geoms", [geometry])) == 1, code


def test_a_carved_gadm_unit_is_its_prefectures_and_leaves_its_parent():
    adm1 = gpd.GeoDataFrame({"GID_1": ["XXX.1_1", "XXX.2_1"], "NAME_1": ["One", "Two"], "NL_NAME_1": ["", ""],
                             "ENGTYPE_1": ["Region", "Region"], "COUNTRY": ["X", "X"]},
                            geometry=[box(0, 0, 2, 2), box(2, 0, 4, 2)], crs="EPSG:4326").set_index("GID_1", drop=False)
    adm2 = gpd.GeoDataFrame({"GID_2": ["XXX.1.1_1", "XXX.1.2_1"], "GID_1": ["XXX.1_1", "XXX.1_1"]},
                            geometry=[box(0, 0, 1, 2), box(1, 0, 2, 2)], crs="EPSG:4326").set_index("GID_2", drop=False)
    saved = dict(boundaries.GADM_CARVED)
    try:
        boundaries.GADM_CARVED.clear()
        boundaries.GADM_CARVED["XX-N"] = ("XXX", "New", "Region", ("XXX.1.2_1",))
        out = boundaries.carve_gadm(adm1, adm2, "XXX")
    finally:
        boundaries.GADM_CARVED.clear()
        boundaries.GADM_CARVED.update(saved)
    assert out.loc["XX-N", "geometry"].equals(box(1, 0, 2, 2))
    assert out.loc["XX-N", "NAME_1"] == "New" and out.loc["XX-N", "GID_1"] == "XX-N"
    assert out.loc["XXX.1_1", "geometry"].area == pytest.approx(2.0)
    assert out.loc["XXX.2_1", "geometry"].equals(box(2, 0, 4, 2))


def test_gadm_ground_moved_goes_to_the_receiver_with_its_strip():
    adm1 = gpd.GeoDataFrame({"GID_1": ["R", "G"]}, geometry=[box(0, 0, 1, 1), box(1, 0, 5, 1)],
                            crs="EPSG:4326").set_index("GID_1", drop=False)
    # The clip stops 0.01 short of the giver's north edge: the thin strip it leaves goes to the receiver.
    out = boundaries.move_gadm_ground(adm1, {"R": ("G", box(1, 0, 2.99, 0.99))})
    assert out.loc["R", "geometry"].area == pytest.approx(2.99, rel=2e-3)
    assert out.loc["G", "geometry"].area == pytest.approx(2.01, rel=3e-3)
    assert out.loc["G", "geometry"].distance(box(1, 0.99, 2.9, 1)) > 0


# --- the keys -----------------------------------------------------------------------------------------


def test_each_table_moves_only_its_own_countrys_key(store):
    """The new tables are sliced by country: emptying one leaves every other country's component as it was."""
    from src.config import RunConfig

    cfg = RunConfig.load(Path("config.toml"))
    for name, moved, still in (("OVERTURE_UNITS_CUT", "COG", "IRQ"), ("GADM_CARVED", "GIN", "FRA"),
                               ("GADM_GROUND_MOVED", "EGY", "FRA"), ("OVERTURE_ISLANDS_FROM_GADM", "PER", "GRC"),
                               ("OVERTURE_COUNTY_UNITS", "PER", "GRC"),
                               ("OVERTURE_PARTS_DROPPED", "PER", "GRC")):
        before = {iso3: datastamp.country_component(store, cfg, iso3) for iso3 in (moved, still)}
        saved = dict(getattr(boundaries, name))
        try:
            getattr(boundaries, name).clear()
            after = {iso3: datastamp.country_component(store, cfg, iso3) for iso3 in (moved, still)}
        finally:
            getattr(boundaries, name).update(saved)
        assert before[moved] != after[moved], name
        assert before[still] == after[still], name


# --- the datasets as the build reads them -----------------------------------------------------------


@needs_wb
def test_angola_is_the_21_provinces_with_each_seat_inside(store):
    f = store.subdivision_frame("AGO")
    assert set(f.index) == set(boundaries.WORLDBANK_CODES["AGO"].values())
    # The PCGN factfile's seats (Edition 2, April 2025, web:e0e617c13396e113).
    seats = {"AO-CDO": (20.365, -15.796), "AO-CGO": (17.684, -14.656), "AO-IBE": (13.688, -9.109),
             "AO-MLE": (22.904, -11.893), "AO-MOX": (19.917, -11.783), "AO-LUA": (13.234, -8.838),
             "AO-BGO": (13.664, -8.58)}
    for code, (lon, lat) in seats.items():
        assert unit_at(f, lon, lat) == [code], code
    assert store.record(store.adm1_codes("AGO", "wb")[0]).sources[0].startswith("World Bank Official Boundaries")


@needs_ovt
def test_congo_is_15_departments_with_each_seat_inside(store):
    f = store.subdivision_frame("COG")
    assert len(f) == 15 and {"CG-17", "CG-18", "CG-19"} <= set(f.index)
    points = {"CG-17": [(15.51444, -3.57778), (16.17361, -3.21472)],          # Odziba, Ngabé
              "CG-18": [(15.86444, -1.87639)],                                  # Gamboma
              "CG-19": [(16.79921, -1.21982), (17.11389, -1.03806), (17.60722, -0.65)],  # Mossaka, Loukoléla, Liranga
              "CG-12": [(14.76465, -4.35859)], "CG-14": [(14.75333, -2.54472)],  # Kinkala, Djambala
              "CG-8": [(15.89988, -0.48193)], "CG-7": [(18.05981, 1.61804)]}    # Owando, Impfondo
    for code, places in points.items():
        for lon, lat in places:
            assert unit_at(f, lon, lat) == [code], (code, lon, lat)
    for code in f.index:
        geometry = f.loc[code, "geometry"]
        assert len(getattr(geometry, "geoms", [geometry])) == 1, code
    # Brazzaville with Kintélé (Loi n° 29-2024): about 620 km2, where GADM's city is about 100.
    assert 550e6 < f.to_crs(boundaries.EQUAL_AREA).loc["CG-BZV", "geometry"].area < 700e6
    total = sum(g.area for g in f.geometry)
    assert total == pytest.approx(boundaries.union_all(list(f.geometry)).area, rel=1e-6)


@needs_gadm
def test_guinea_carves_siguiri_and_beyla_from_gadms_prefectures(store):
    f = store.subdivision_frame("GIN")
    assert {"GN-S", "GN-Y"} <= set(f.index) and len(f) == 10
    for code, (lon, lat) in {"GN-S": (-9.16852, 11.42282), "GN-Y": (-8.64869, 8.69011), "GN-K": (-9.30568, 10.38542),
                             "GN-N": (-8.8179, 7.75624), "GN-N ": (-9.47167, 8.54083)}.items():
        assert unit_at(f, lon, lat) == [code.strip()], code      # Nzérékoré, Macenta stay in GIN.8_1
    record = store.record(next(c for c in store.adm1_codes("GIN", "gadm") if c.value == "GN-S"))
    assert (record.name_en, record.category) == ("Siguiri", "region")


@needs_gadm
def test_kouankan_is_in_beyla_region_and_not_in_nzerekore(store):
    """The decree of 20 August 2026 puts the prefecture of Kouankan in Beyla Region (ruled 2026-10-21 by Jens Nordmark
    (@nordmarj)): GADM's Kouankan sub-prefecture of Macenta, GIN.8.4.6_1, is carved into GN-Y and out of GIN.8_1."""
    f = store.subdivision_frame("GIN")
    kouankan = store.adm3("GIN").loc["GIN.8.4.6_1", "geometry"]
    inside = kouankan.representative_point()
    assert unit_at(f, inside.x, inside.y) == ["GN-Y"]
    assert unit_at(f, -9.13861, 8.44222) == ["GN-Y"]                      # Kouankan town
    assert f.loc["GN-Y", "geometry"].intersection(kouankan).area == pytest.approx(kouankan.area, rel=1e-6)
    assert f.loc["GN-N", "geometry"].intersection(kouankan).area < 1e-9
    beyla = store.adm2("GIN").loc["GIN.8.1_1", "geometry"]
    assert f.loc["GN-Y", "geometry"].area == pytest.approx(beyla.area + kouankan.area, rel=1e-6)
    for code in ("GN-Y", "GN-N"):
        geometry = f.loc[code, "geometry"]
        assert len(getattr(geometry, "geoms", [geometry])) == 1, code


def test_a_carved_gadm_unit_may_take_a_third_level_unit_and_refuses_one_missing():
    adm1 = gpd.GeoDataFrame({"GID_1": ["XXX.1_1", "XXX.2_1"], "NAME_1": ["One", "Two"]},
                            geometry=[box(0, 0, 2, 2), box(2, 0, 4, 2)], crs="EPSG:4326").set_index("GID_1", drop=False)
    adm2 = gpd.GeoDataFrame({"GID_2": ["XXX.1.1_1", "XXX.1.2_1"], "GID_1": ["XXX.1_1", "XXX.1_1"]},
                            geometry=[box(0, 0, 1, 2), box(1, 0, 2, 2)], crs="EPSG:4326").set_index("GID_2", drop=False)
    adm3 = gpd.GeoDataFrame({"GID_3": ["XXX.1.1.1_1", "XXX.1.1.2_1"], "GID_2": ["XXX.1.1_1"] * 2,
                             "GID_1": ["XXX.1_1"] * 2},
                            geometry=[box(0, 0, 1, 1), box(0, 1, 1, 2)], crs="EPSG:4326").set_index("GID_3", drop=False)
    saved = dict(boundaries.GADM_CARVED)
    try:
        boundaries.GADM_CARVED.clear()
        boundaries.GADM_CARVED["XX-N"] = ("XXX", "New", "Region", ("XXX.1.2_1", "XXX.1.1.2_1"))
        assert boundaries.carved_levels("XXX") == {2, 3}
        out = boundaries.carve_gadm(adm1, adm2, "XXX", adm3)
        with pytest.raises(LookupError, match="lacks"):
            boundaries.carve_gadm(adm1, adm2, "XXX")                    # a third-level GID with no third level
        boundaries.GADM_CARVED["XX-N"] = ("XXX", "New", "Region", ("XXX.1.2_1", "XXX.1.1.9_1"))
        with pytest.raises(LookupError, match="lacks"):
            boundaries.carve_gadm(adm1, adm2, "XXX", adm3)              # a GID the file does not hold
    finally:
        boundaries.GADM_CARVED.clear()
        boundaries.GADM_CARVED.update(saved)
    assert out.loc["XX-N", "geometry"].area == pytest.approx(3.0)
    assert out.loc["XXX.1_1", "geometry"].area == pytest.approx(1.0)
    assert out.loc["XXX.2_1", "geometry"].equals(box(2, 0, 4, 2))


@needs_ovt
def test_oman_puts_each_wilayat_in_its_2011_governorate(store):
    f = store.subdivision_frame("OMN")
    assert len(f) == 11
    assert unit_at(f, 59.20093, 22.21684) == ["OM-SJ"]        # Al Kamil wal Wafi
    assert unit_at(f, 58.51505, 22.98056) == ["OM-SS"]        # Dima
    assert unit_at(f, 59.52889, 22.56667) == ["OM-SJ"]        # Sur
    assert unit_at(f, 58.53337, 22.69057) == ["OM-SS"]        # Ibra


@needs_gadm
@needs_ovt
def test_luxor_holds_its_2009_districts_and_qena_keeps_qus(store):
    f = store.subdivision_frame("EGY")
    for lon, lat in ((32.6421, 25.69893), (32.54305, 25.61988), (32.55402, 25.29336)):   # Luxor, Armant, Esna
        assert unit_at(f, lon, lat) == ["EG-LX"]
    for lon, lat in ((32.7267, 26.1642), (32.76287, 25.91544)):                          # Qena, Qus
        assert unit_at(f, lon, lat) == ["EG-KN"]
    assert len(f) == 27


@needs_gadm
def test_a_carved_card_draws_its_parents_siblings(store):
    """A carved unit's siblings are GADM's carved first level, as on its parent's card - never the ISO-keyed frame,
    which for a GADM country is Natural Earth's (Guinea's 34 prefectures; found in review, 2026-10-20)."""
    from src.codes import Level, RegionCode

    def drawn(value):
        code = RegionCode(value=value, level=Level.ADM1, country="GIN")
        layer = next(frame for frame, role in store.context(code) if role == "siblings")
        return set(layer["GID_1"]) | {value}

    for carved, parent in (("GN-S", "GN-K"), ("GN-Y", "GN-N")):
        assert drawn(carved) == drawn(parent) == set(store.subdivision_frame("GIN")["GID_1"]), carved
