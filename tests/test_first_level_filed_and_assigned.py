"""Two first-level routes no dataset gave a country before (ruled 2026-12-21 by Jens Nordmark (@nordmarj)).

GADM files Hong Kong's 18 districts inside its China file, at level 2 under the unit CHN.HKG, each on a GID that
already carries Hong Kong's code (`HKG.1_1`): `boundaries.GADM_FILED_IN` says so, and `adm1` reads them as Hong
Kong's first level. geoBoundaries draws Niue's 14 villages with no `shapeISO`: `boundaries.GB_ASSIGNED_CODES` gives
each its card code by its `shapeID`, and `GB_CATEGORY` their type. Each route acts only where a row names the country,
so every other country reads, records and keys exactly as before.
"""

from __future__ import annotations

import geopandas as gpd
import pandas as pd
import pytest
from shapely.geometry import box

from src import boundaries, datasets, datastamp, judgements
from src.boundaries import BoundaryStore
from src.codes import Level, RegionCode

# --- the judgement rows ------------------------------------------------------------------------------------------


def _one(table: str, row: dict[str, str]) -> dict[str, object]:
    """The constants one row builds, as `judgements.load` builds them."""
    out = {name: (set() if name in judgements.SETS | judgements.PLAIN_SETS else {}) for name in judgements.NAMES}
    problems = []

    def put(name, key, value, where):
        if key in out[name]:
            problems.append(key)
        out[name][key] = value

    kind = tuple(row[c] for c in judgements.KIND_COLUMNS[table])
    judgements._one(table, judgements.KINDS[table][kind], {**row, "#why": "a reason"}, put, out, "here")
    assert not problems
    return out


def test_a_gb_assigned_row_codes_a_unit_by_its_shape_id_per_country():
    out = _one("dataset_codes.tsv", {"dataset": "gb", "kind": "assigned", "country": "NIU",
                                     "unit": "93272968B74056989697157", "code": "NU-HK"})
    assert out["GB_ASSIGNED_CODES"] == {"NIU": {"93272968B74056989697157": "NU-HK"}}


def test_a_gadm_filed_in_row_names_the_unit_that_is_the_country():
    out = _one("dataset_codes.tsv", {"dataset": "gadm", "kind": "filed-in", "country": "HKG", "unit": "CHN.HKG",
                                     "code": "HKG"})
    assert out["GADM_FILED_IN"] == {"HKG": "CHN.HKG"}
    with pytest.raises(ValueError, match="its code is HKG"):
        _one("dataset_codes.tsv", {"dataset": "gadm", "kind": "filed-in", "country": "HKG", "unit": "CHN.HKG",
                                   "code": "HKG.1_1"})


def test_a_gb_type_row_gives_the_country_its_category():
    out = _one("dataset_types.tsv", {"dataset": "gb", "country": "NIU", "word": "-", "category": "village"})
    assert out["GB_CATEGORY"] == {"NIU": "village"}


def test_the_three_constants_are_exported_and_shaped():
    assert isinstance(boundaries.GB_ASSIGNED_CODES, dict)
    assert all(isinstance(v, dict) for v in boundaries.GB_ASSIGNED_CODES.values())
    assert all(isinstance(v, str) for v in boundaries.GADM_FILED_IN.values())
    assert all(isinstance(v, str) for v in boundaries.GB_CATEGORY.values())


# --- geoBoundaries: codes by shapeID ----------------------------------------------------------------------------

UNITS = {"ID1": ("Alpha", box(0, 0, 1, 1)), "ID2": ("Beta", box(1, 0, 2, 1)), "ID3": ("Gamma", box(0, 1, 2, 2))}
CODES = {"ID1": "NU-AL", "ID2": "NU-BE", "ID3": "NU-GA"}


def _gb_file(tmp_path, units=UNITS, iso=None) -> BoundaryStore:
    """A geoBoundaries ADM1 file of Niue in a scratch data folder, and a bare store over it."""
    folder = tmp_path / boundaries.GEOBOUNDARIES_DIR
    folder.mkdir(parents=True, exist_ok=True)
    ids = list(units)
    gdf = gpd.GeoDataFrame({"shapeName": [units[i][0] for i in ids], "shapeISO": iso or [""] * len(ids),
                            "shapeID": ids, "shapeGroup": "NIU", "shapeType": "ADM1"},
                           geometry=[units[i][1] for i in ids], crs="EPSG:4326")
    gdf.to_file(folder / boundaries.GEOBOUNDARIES_FILE.format(iso3="NIU"), driver="GeoJSON")
    return _offline(BoundaryStore(tmp_path, allow_download=False, subdivision_sources={"NIU": "gb"}))


def _offline(store: BoundaryStore) -> BoundaryStore:
    """A bare store that reads no country table: the continent and the parent's row are a record's only reads of it."""
    def no_row(iso3):
        raise LookupError(iso3)

    store._continent_of = lambda iso3: "Somewhere"
    store._country_row = no_row
    return store


@pytest.fixture
def niue_rows(monkeypatch):
    monkeypatch.setattr(boundaries, "GB_ASSIGNED_CODES", {"NIU": dict(CODES)})
    monkeypatch.setattr(boundaries, "GB_CATEGORY", {"NIU": "village"})
    monkeypatch.setattr(boundaries, "GEOBOUNDARIES_TERMS", {**boundaries.GEOBOUNDARIES_TERMS,
                                                            ("NIU", 1): ("Somewhere", "CC BY 4.0")})


def test_a_file_coded_by_shape_id_is_read_on_its_rows(tmp_path, niue_rows):
    store = _gb_file(tmp_path)
    frame = store.admin1_gb("NIU")
    assert sorted(frame.index) == ["NU-AL", "NU-BE", "NU-GA"]
    assert frame.at["NU-BE", "shapeName"] == "Beta"
    assert frame.at["NU-BE", "geometry"].equals(box(1, 0, 2, 1))
    assert [c.value for c in store.adm1_codes("NIU", "gb")] == ["NU-AL", "NU-BE", "NU-GA"]
    record = store._adm1_record(RegionCode(value="NU-GA", level=Level.ADM1, country="NIU"))
    assert (record.name_en, record.category) == ("Gamma", "village")
    assert record.sources == [boundaries.geoboundaries_attribution("NIU", 1)]


@pytest.mark.parametrize("units,iso,codes,problem", [
    (UNITS, ["", "NU-XX", ""], CODES, "writes shapeISO NU-XX"),
    ({**UNITS, "ID4": ("Delta", box(5, 5, 6, 6))}, None, CODES, r"no code for Delta \(ID4\)"),
    ({k: UNITS[k] for k in ("ID1", "ID2")}, None, CODES, "no unit ID3 in the file"),
    (UNITS, None, {**CODES, "ID3": "NU-AL"}, "NU-AL given to more than one unit"),
], ids=["shapeISO written", "a unit with no row", "a row with no unit", "a code twice"])
def test_a_file_that_disagrees_with_its_rows_is_refused(tmp_path, monkeypatch, units, iso, codes, problem):
    monkeypatch.setattr(boundaries, "GB_ASSIGNED_CODES", {"NIU": codes})
    store = _gb_file(tmp_path, units, iso)
    with pytest.raises(LookupError, match=problem):
        store.admin1_gb("NIU")


def test_without_rows_the_file_is_read_on_shape_iso_as_before(tmp_path, monkeypatch):
    monkeypatch.setattr(boundaries, "GB_ASSIGNED_CODES", {})
    store = _gb_file(tmp_path)
    with pytest.raises(LookupError, match="has no ISO 3166-2 code"):
        store.admin1_gb("NIU")


def test_the_category_falls_back_to_region_where_no_row_names_the_country(tmp_path, niue_rows, monkeypatch):
    monkeypatch.setattr(boundaries, "GB_CATEGORY", {})
    store = _gb_file(tmp_path)
    assert store._adm1_record(RegionCode(value="NU-AL", level=Level.ADM1, country="NIU")).category == "region"


# --- GADM: a country filed inside another's file ---------------------------------------------------------------


def _gadm_holder(tmp_path, gids=("HKG.1_1", "HKG.2_1"), parent="CHN.HKG") -> BoundaryStore:
    """A holder's GADM file (`gadm41_CHN.gpkg`) with a level-2 layer: units under ``parent`` and one elsewhere."""
    rows = [{"GID_2": g, "GID_0": "CHN", "COUNTRY": "China", "GID_1": parent, "NAME_1": "Hong Kong",
             "NL_NAME_1": "NA", "NAME_2": f"District {n}", "VARNAME_2": "NA", "NL_NAME_2": "NA", "TYPE_2": "District",
             "ENGTYPE_2": "District", "CC_2": "NA", "HASC_2": f"HK.D{n}", "geometry": box(n, 0, n + 1, 1)}
            for n, g in enumerate(gids)]
    rows.append({"GID_2": "CHN.6.1_1", "GID_0": "CHN", "COUNTRY": "China", "GID_1": "CHN.6_1", "NAME_1": "Guangdong",
                 "NL_NAME_1": "NA", "NAME_2": "Elsewhere", "VARNAME_2": "NA", "NL_NAME_2": "NA", "TYPE_2": "Dìjíshì",
                 "ENGTYPE_2": "Prefecture City", "CC_2": "NA", "HASC_2": "NA", "geometry": box(9, 9, 10, 10)})
    gpd.GeoDataFrame(rows, crs="EPSG:4326").to_file(tmp_path / "gadm41_CHN.gpkg", layer="ADM_ADM_2", driver="GPKG")
    return _offline(BoundaryStore(tmp_path, allow_download=False))


def test_a_filed_in_country_reads_the_children_of_its_unit_as_its_first_level(tmp_path, monkeypatch):
    monkeypatch.setattr(boundaries, "GADM_FILED_IN", {"HKG": "CHN.HKG"})
    store = _gadm_holder(tmp_path)
    frame = store.adm1("HKG")
    assert list(frame.index) == ["HKG.1_1", "HKG.2_1"]
    # The level's columns under the first level's names; the parent's own dropped.
    assert frame.at["HKG.2_1", "NAME_1"] == "District 1"
    assert frame.at["HKG.2_1", "ENGTYPE_1"] == "District"
    assert frame.at["HKG.2_1", "HASC_1"] == "HK.D1"
    assert not any(c.endswith("_2") for c in frame.columns)
    record = store._adm1_record(RegionCode(value="HKG.1_1", level=Level.ADM1, country="HKG"))
    assert (record.name_en, record.category) == ("District 0", "district")
    assert record.sources == [boundaries.gadm_attribution("HKG")]
    assert [c.value for c in store.adm1_codes("HKG", "gadm")] == ["HKG.1_1", "HKG.2_1"]


def test_a_child_whose_gid_is_not_the_countrys_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(boundaries, "GADM_FILED_IN", {"HKG": "CHN.HKG"})
    store = _gadm_holder(tmp_path, gids=("HKG.1_1", "CHN.33.2_1"))
    with pytest.raises(LookupError, match="CHN.33.2_1, which do not carry the code HKG"):
        store.adm1("HKG")


def test_a_unit_with_no_children_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(boundaries, "GADM_FILED_IN", {"HKG": "CHN.HKG"})
    store = _gadm_holder(tmp_path, parent="CHN.MAC")
    with pytest.raises(LookupError, match="no second-level unit under CHN.HKG"):
        store.adm1("HKG")


def test_without_a_row_the_country_asks_for_its_own_file_as_before(tmp_path, monkeypatch):
    monkeypatch.setattr(boundaries, "GADM_FILED_IN", {})
    store = _gadm_holder(tmp_path)
    with pytest.raises(FileNotFoundError, match="gadm41_HKG.gpkg"):
        store.adm1("HKG")
    assert boundaries.gadm_file_code("HKG") == "HKG"
    assert boundaries.gadm_file_code("KOS") == "XKO"


def test_the_file_code_is_the_holders_where_a_row_names_the_country(monkeypatch):
    monkeypatch.setattr(boundaries, "GADM_FILED_IN", {"HKG": "CHN.HKG"})
    assert boundaries.gadm_file_code("HKG") == "CHN"
    assert boundaries.gadm_file_code("BRA") == "BRA"


# --- the map keys: sliced to the country a row names -------------------------------------------------------------


class _Store:
    """What `country_component` reads of a store, for one GADM and one geoBoundaries country."""

    def __init__(self, data_dir, sources):
        self.data_dir = data_dir
        self.no_subdivisions = set()
        self.gadm_adm1_stale = set()
        self.overture_dir = None
        self._sources = sources

    def subdivision_source(self, iso3):
        return self._sources.get(iso3, "gadm")

    def alpha3_to_alpha2(self):
        return {"HKG": "HK", "NIU": "NU", "BRA": "BR", "EST": "EE"}

    def overture_base_digest(self, which, bbox):
        return [[which, list(bbox)]]


def _components(tmp_path, monkeypatch, **tables):
    for name, value in tables.items():
        monkeypatch.setattr(boundaries, name, value)
    store = _Store(tmp_path, {"NIU": "gb", "EST": "gb"})
    return {iso3: datastamp.country_component(store, None, iso3) for iso3 in ("HKG", "BRA", "NIU", "EST")}


def test_each_row_moves_its_own_countrys_component_and_no_other(tmp_path, monkeypatch):
    for name in ("gadm41_CHN.gpkg", "gadm41_BRA.gpkg"):
        (tmp_path / name).write_bytes(name.encode())
    before = _components(tmp_path, monkeypatch, GADM_FILED_IN={}, GB_ASSIGNED_CODES={}, GB_CATEGORY={})
    after = _components(tmp_path, monkeypatch, GADM_FILED_IN={"HKG": "CHN.HKG"},
                        GB_ASSIGNED_CODES={"NIU": {"ID1": "NU-AL"}}, GB_CATEGORY={"NIU": "village"})
    assert {k for k in before if before[k] != after[k]} == {"HKG", "NIU"}
    category_only = _components(tmp_path, monkeypatch, GADM_FILED_IN={}, GB_ASSIGNED_CODES={},
                                GB_CATEGORY={"NIU": "village"})
    assert {k for k in before if before[k] != category_only[k]} == {"NIU"}


# --- the real datasets, where they are on disk -------------------------------------------------------------------


def _real_store() -> BoundaryStore:
    return BoundaryStore(datasets.path("boundaries"), allow_download=False)


def test_gadms_china_file_holds_hong_kongs_18_districts_on_its_own_gids(monkeypatch):
    if not (datasets.path("boundaries") / "gadm41_CHN.gpkg").exists():
        pytest.skip("GADM 4.1's China file is not on disk")
    monkeypatch.setattr(boundaries, "GADM_FILED_IN", {"HKG": "CHN.HKG"})
    frame = _real_store().adm1("HKG")
    assert sorted(frame.index, key=lambda g: int(g[4:-2])) == [f"HKG.{n}_1" for n in range(1, 19)]
    assert set(frame["ENGTYPE_1"]) == {"District"}
    assert frame.at["HKG.17_1", "NAME_1"] == "Yau Tsim Mong"
    if "HKG" in boundaries.GADM_FILED_IN:  # once the row is in the table, it names the same unit
        assert boundaries.GADM_FILED_IN["HKG"] == "CHN.HKG"


def test_geoboundaries_niue_file_has_no_shape_iso_and_14_units(monkeypatch):
    path = datasets.path("boundaries") / boundaries.GEOBOUNDARIES_DIR / boundaries.GEOBOUNDARIES_FILE.format(iso3="NIU")
    if not path.exists():
        pytest.skip("geoBoundaries' Niue ADM1 file is not on disk")
    raw = gpd.read_file(path, engine="pyogrio")
    assert len(raw) == 14 and raw["shapeISO"].fillna("").str.strip().eq("").all()
    rows = boundaries.GB_ASSIGNED_CODES.get("NIU") or {sid: f"NU-{n:02d}" for n, sid in enumerate(raw["shapeID"])}
    monkeypatch.setattr(boundaries, "GB_ASSIGNED_CODES", {"NIU": rows})
    frame = _real_store().admin1_gb("NIU")
    assert sorted(frame.index) == sorted(rows.values())
    assert pd.Series(frame["shapeName"]).is_unique
