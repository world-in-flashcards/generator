"""Other-area cards drawn as the union of listed cards (`boundaries.TIER_UNIONS`: the Kurdistan Region and Zanzibar),
Overture's counties as a country's first level (`ovt2`: Serbia's districts) and a region that is no unit named with its
country (`OVERTURE_COUNTRY_NOT_UNITS`: Central Serbia beside Vojvodina), all ruled 2026-12-15 by Jens Nordmark
(@nordmarj)."""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import pandas as pd
import pytest
from shapely.geometry import box

from src import boundaries, config, datastamp, judgements, notes
from src.boundaries import RegionRecord
from src.codes import Level, RegionCode
from src import datasets

DATA = datasets.path() / "boundaries"
REPO = Path(__file__).resolve().parent.parent


def _code(value, iso3):
    return RegionCode(value=value, level=Level.ADM1, country=iso3)


# --- the tables -----------------------------------------------------------------------------------------------------

def test_the_rulings_are_in_the_tables():
    assert boundaries.TIER_UNITS["IQ-KR"] == "union" and boundaries.TIER_UNITS["TZ-ZN"] == "union"
    assert boundaries.TIER_UNITS["RS-VO"] == "ovt"
    assert boundaries.TIER_UNIONS["IQ-KR"][2] == ("IQ-AR", "IQ-DA", "IQ-SU", "IQ-HA")
    assert boundaries.TIER_UNIONS["TZ-ZN"][2] == ("TZ-06", "TZ-07", "TZ-10", "TZ-11", "TZ-15")
    assert set(boundaries.TIER_UNIONS) == {c for c, s in boundaries.TIER_UNITS.items() if s == "union"}
    assert sorted(boundaries.OVERTURE_COUNTY_CODES["SRB"].values()) == [f"RS-{n:02d}" for n in range(25)]
    assert boundaries.OVERTURE_COUNTRY_NOT_UNITS == {"CHN": ("Q230830",), "SRB": ("Q190773",)}
    assert "SRB" not in {c.split("-")[0] for c in boundaries.OVERTURE_ASSIGNED_CODES.values()}


def _level0_table(tmp_path, rows):
    import shutil

    for table in judgements.COLUMNS:
        shutil.copy(judgements.NOTES / table, tmp_path / table)
    header = "\t".join(list(judgements.COLUMNS["level0_units.tsv"]) + ["#why"])
    (tmp_path / "level0_units.tsv").write_text(header + "\n" + "\n".join(rows) + "\n", encoding="utf-8")


def test_a_union_row_names_its_members_name_and_category(tmp_path):
    _level0_table(tmp_path, ["XX-AB\ttier\tunion\tXX-01,XX-02\tAb\t-\t-\tregion\twhy"])
    out = judgements.load(tmp_path)
    assert out["TIER_UNITS"] == {"XX-AB": "union"}
    assert out["TIER_UNIONS"] == {"XX-AB": ("Ab", "region", ("XX-01", "XX-02"))}


@pytest.mark.parametrize("row", ["XX-AB\ttier\tunion\t-\tAb\t-\t-\tregion\twhy",
                                 "XX-AB\ttier\tunion\tXX-01\t-\t-\t-\tregion\twhy",
                                 "XX-AB\ttier\tunion\tXX-01\tAb\t-\t-\t-\twhy",
                                 "XX-AB\ttier\tovt\tXX-01\t-\t-\t-\t-\twhy"])
def test_a_union_row_without_its_parts_or_a_dataset_row_with_members_is_refused(tmp_path, row):
    _level0_table(tmp_path, [row])
    with pytest.raises(judgements.JudgementTableError):
        judgements.load(tmp_path)


def test_a_county_code_and_a_countrys_not_a_unit_row_are_read_per_country(tmp_path):
    import shutil

    for table in judgements.COLUMNS:
        shutil.copy(judgements.NOTES / table, tmp_path / table)
    header = "\t".join(list(judgements.COLUMNS["dataset_codes.tsv"]) + ["#why"])
    (tmp_path / "dataset_codes.tsv").write_text(header + "\novt2\tassigned\tXXX\tQ1\tXX-01\twhy\n"
                                                "ovt\tnot-a-unit\tXXX\tQ2\t-\twhy\n", encoding="utf-8")
    out = judgements.load(tmp_path)
    assert out["OVERTURE_COUNTY_CODES"] == {"XXX": {"Q1": "XX-01"}}
    assert out["OVERTURE_COUNTRY_NOT_UNITS"] == {"XXX": ("Q2",)}
    (tmp_path / "dataset_codes.tsv").write_text(header + "\novt\tnot-a-unit\tXXX\tQ2\tXX-02\twhy\n", encoding="utf-8")
    with pytest.raises(judgements.JudgementTableError):
        judgements.load(tmp_path)


# --- a card drawn as the union of listed cards -----------------------------------------------------------------------

class _UnionStore(boundaries.BoundaryStore):
    """A store whose first-level cards are boxes: XX-01 and XX-02 inside XX-AB, XX-03 outside."""

    def __init__(self):
        self.boxes = {"XX-01": box(0, 0, 1, 1), "XX-02": box(1, 0, 2, 1), "XX-03": box(2, 0, 3, 1),
                      "YY-01": box(5, 5, 6, 6)}
        self.defunct = {}

    def country_geometry(self, iso3):
        return {"XXX": box(0, 0, 3, 1), "YYY": box(5, 5, 6, 6)}[iso3]

    def _country_of(self, value):
        return {"XX": "XXX", "YY": "YYY"}[str(value)[:2]]

    def record(self, code):
        if code.value in boundaries.TIER_UNIONS:
            return self._union_record(code)
        return RegionRecord(code=code, name_en=code.value, name_native="", category="region", admin="Xland",
                            continent="Asia", geometry=self.boxes[code.value], sources=[f"source of {code.value}"])


def test_a_union_card_is_its_members_ground_exactly_and_its_own_only_sibling(monkeypatch):
    monkeypatch.setattr(boundaries, "TIER_UNITS", {"XX-AB": "union"})
    monkeypatch.setattr(boundaries, "TIER_UNIONS", {"XX-AB": ("Ab", "region", ("XX-01", "XX-02"))})
    store = _UnionStore()
    ab = _code("XX-AB", "XXX")
    record = store._union_record(ab)
    assert record.geometry.equals(box(0, 0, 2, 1))
    assert (record.name_en, record.category, record.admin) == ("Ab", "region", "Xland")
    assert record.sources == ["source of XX-01", "source of XX-02"]
    assert store.apart_source(ab) == "union"
    frame = store._source_frame("XXX", "union")
    # The card, and the rest of its country as a sibling row that is no card: drawn as land, never left to the gap.
    assert list(frame.index) == ["XX-AB", "XXX-rest"] and frame["GID_1"].tolist() == ["XX-AB", "XXX-rest"]
    assert frame.geometry.iloc[0].equals(box(0, 0, 2, 1))
    assert frame.geometry.iloc[1].equals(box(2, 0, 3, 1))
    with pytest.raises(LookupError):
        store.union_frame("YYY")


def test_a_union_of_another_countrys_card_or_of_another_union_is_refused(monkeypatch):
    store = _UnionStore()
    monkeypatch.setattr(boundaries, "TIER_UNITS", {"XX-AB": "union", "XX-CD": "union"})
    monkeypatch.setattr(boundaries, "TIER_UNIONS", {"XX-AB": ("Ab", "region", ("XX-01", "YY-01")),
                                                    "XX-CD": ("Cd", "region", ("XX-AB",))})
    with pytest.raises(LookupError, match="YY-01"):
        store._union_record(_code("XX-AB", "XXX"))
    with pytest.raises(LookupError, match="XX-AB"):
        store._union_record(_code("XX-CD", "XXX"))


def test_a_union_card_takes_the_third_level():
    kr = _code("IQ-KR", "IRQ")
    assert notes.card_level(kr) == notes.OTHER_AREA
    assert notes.card_level(_code("IQ-AR", "IRQ")) == "subdivision"
    from src import sharedmaps

    assert sharedmaps.group_of("TZ-ZN") == "other-area" and sharedmaps.group_of("TZ-15") == ""


# --- Overture's counties as a first level ---------------------------------------------------------------------------

def _county_store(monkeypatch, codes, counties):
    store = boundaries.BoundaryStore.__new__(boundaries.BoundaryStore)
    monkeypatch.setattr(boundaries, "OVERTURE_COUNTY_CODES", {"XXX": codes})
    frame = gpd.GeoDataFrame({"division": [c[0] for c in counties], "wikidata": [c[1] for c in counties],
                              "name_en": [c[0].upper() for c in counties], "name_local": [c[0] for c in counties]},
                             geometry=[box(i, 0, i + 1, 1) for i in range(len(counties))], crs="EPSG:4326")
    frame = frame.set_index("division", drop=False)
    monkeypatch.setattr(store, "admin2_ovt", lambda iso3: frame, raising=False)
    return store


def test_ovt2_codes_each_county_by_its_item(monkeypatch):
    store = _county_store(monkeypatch, {"Q1": "XX-01", "Q2": "XX-02"}, [("b", "Q2"), ("a", "Q1")])
    frame = store.admin1_ovt2("XXX")
    assert list(frame.index) == ["XX-01", "XX-02"]
    assert frame.loc["XX-01", "name_en"] == "A" and frame.loc["XX-02", "wikidata"] == "Q2"
    assert set(frame.columns) >= {"code", "name_en", "name_local", "local_type", "wikidata", "geometry"}


@pytest.mark.parametrize("codes, counties, match", [
    ({"Q1": "XX-01"}, [("a", "Q1"), ("b", "Q2")], "no code"),
    ({"Q1": "XX-01", "Q3": "XX-03"}, [("a", "Q1")], "names no county"),
    ({"Q1": "XX-01", "Q2": "XX-01"}, [("a", "Q1"), ("b", "Q2")], "taken by 2"),
    ({}, [("a", "Q1")], "no rows"),
])
def test_ovt2_refuses_a_county_without_a_code_and_a_code_without_a_county(monkeypatch, codes, counties, match):
    store = _county_store(monkeypatch, codes, counties)
    with pytest.raises(LookupError, match=match):
        store.admin1_ovt2("XXX")


def test_the_sources_file_accepts_ovt2(tmp_path):
    path = tmp_path / "sources.toml"
    path.write_text('default = "gadm"\n[country]\nSRB = "ovt2"\n', encoding="utf-8")
    assert config.load_subdivision_sources(path) == ("gadm", {"SRB": "ovt2"})


# --- the cache key --------------------------------------------------------------------------------------------------

class _StampStore:
    def __init__(self, data_dir, sources):
        self.data_dir, self.sources = data_dir, sources
        self.no_subdivisions, self.gadm_adm1_stale = set(), set()

    def subdivision_source(self, iso3):
        return self.sources.get(iso3, "gadm")

    def alpha3_to_alpha2(self):
        return {"VNM": "VN", "SRB": "RS", "IRQ": "IQ"}

    def _country_of(self, value):
        return {"IQ": "IRQ", "RS": "SRB", "VN": "VNM"}[str(value)[:2]]


def test_a_countrys_not_a_unit_row_moves_that_countrys_key_alone(monkeypatch, tmp_path):
    store = _StampStore(tmp_path, {"VNM": "ovt", "SRB": "ovt2"})
    monkeypatch.setattr(boundaries, "OVERTURE_COUNTRY_NOT_UNITS", {})
    vnm, srb = (datastamp.country_component(store, None, iso3, "ovt") for iso3 in ("VNM", "SRB"))
    monkeypatch.setattr(boundaries, "OVERTURE_COUNTRY_NOT_UNITS", {"SRB": ("Q190773",)})
    assert datastamp.country_component(store, None, "VNM", "ovt") == vnm
    assert datastamp.country_component(store, None, "SRB", "ovt") != srb


def test_county_codes_and_union_rows_reach_only_their_own_country(monkeypatch, tmp_path):
    store = _StampStore(tmp_path, {"VNM": "ovt", "SRB": "ovt2", "IRQ": "ovt"})
    monkeypatch.setattr(boundaries, "TIER_UNIONS", {"IQ-KR": ("Kurdistan Region", "region", ("IQ-AR", "IQ-DA"))})
    before = {iso3: datastamp.country_component(store, None, iso3) for iso3 in ("VNM", "SRB", "IRQ")}
    union = datastamp.country_component(store, None, "IRQ", "union")
    county = datastamp.country_component(store, None, "SRB")
    monkeypatch.setattr(boundaries, "OVERTURE_COUNTY_CODES", {"SRB": {"Q1": "RS-01"}})
    monkeypatch.setattr(boundaries, "TIER_UNIONS", {"IQ-KR": ("Kurdistan Region", "region", ("IQ-AR",))})
    assert datastamp.country_component(store, None, "SRB") != county
    assert datastamp.country_component(store, None, "IRQ", "union") != union
    for iso3 in ("VNM", "IRQ"):
        assert datastamp.country_component(store, None, iso3) == before[iso3]


# --- the real data --------------------------------------------------------------------------------------------------

def _real_store():
    cfg = config.RunConfig.load(REPO / "config.toml")
    return boundaries.BoundaryStore.from_config(cfg)


@pytest.mark.skipif(not (DATA / "gadm41_TZA.gpkg").exists(), reason="GADM's Tanzania not downloaded")
def test_zanzibar_is_its_five_region_cards_exactly():
    from shapely import union_all

    store = _real_store()
    zn = store.record(_code("TZ-ZN", "TZA"))
    members = union_all([store.record(_code(c, "TZA")).geometry for c in boundaries.TIER_UNIONS["TZ-ZN"][2]])
    assert zn.geometry.symmetric_difference(members).area == pytest.approx(0, abs=1e-12)
    assert [c.value for c in store.adm1_codes("TZA", "gadm")][-1] == "TZ-ZN"
    siblings = [f for f, role in store.context(_code("TZ-ZN", "TZA")) if role == "siblings"]
    # The one sibling is the rest of Tanzania: no first-level card is drawn on the area's card.
    assert [list(f.index) for f in siblings] == [["TZA-rest"]]
    rest = siblings[0].geometry.iloc[0]
    assert rest.intersection(zn.geometry).area == pytest.approx(0, abs=1e-9)
    gap = store.subdivision_gap(_code("TZ-ZN", "TZA"))
    assert gap is None or gap.area < 1e-3 * rest.area      # slivers between the outline and the cards at most


@pytest.mark.skipif(not (datasets.path("overture")).exists(),
                    reason="the Overture mirror is not on disk")
def test_the_kurdistan_region_and_serbia_on_overture():
    from shapely import union_all

    store = _real_store()
    kr = store.record(_code("IQ-KR", "IRQ"))
    members = union_all([store.record(_code(c, "IRQ")).geometry for c in boundaries.TIER_UNIONS["IQ-KR"][2]])
    assert kr.geometry.symmetric_difference(members).area == pytest.approx(0, abs=1e-12)
    codes = [c.value for c in store.adm1_codes("SRB", "ovt2")]
    assert codes == [f"RS-{n:02d}" for n in range(25)] + ["RS-VO"]
    assert "RS-VO" not in store.subdivision_frame("SRB").index
    vo = store.record(_code("RS-VO", "SRB"))
    assert vo.category == "autonomous province"
    seven = union_all([store.record(_code(f"RS-0{n}", "SRB")).geometry for n in range(1, 8)])
    area = gpd.GeoSeries([vo.geometry.symmetric_difference(seven)], crs="EPSG:4326").to_crs("EPSG:6933").area
    assert area.iloc[0] / 1e6 < 1.0
